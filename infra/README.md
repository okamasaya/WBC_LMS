# AWSで見本を動かす

Lightsailのコンテナ1つと管理型DB1つで動かします。東京リージョンで1日約0.8ドルです（2026年12月31日の公開価格、税別）。

| ファイル | 内容 | 実行する回数 |
| --- | --- | --- |
| `setup.yaml` | 予算アラート、構築用の権限、AI用のグループ | 最初に1回 |
| `demo.yaml` | DBとアプリ | 見本を動かすたび |

どちらもまだAWSでは実行していません。形式の検査（cfn-lint）だけ済んでいます。

## AIに任せる範囲

AI用のグループにできるのは、状態を見ることと、変更案（変更セット）を作ることだけです。変更案の実行とスタックの削除は、管理者がAWSの画面で行います。実際の構築はCloudFormationが専用の権限で行うので、AIにDBやパスワードを直接操作する権限は渡りません。

パスワードはSecrets Managerが自動で作ります。Lightsailの一部の画面とAPIではコンテナの環境変数としてパスワードが見えるため、AI用のグループではそのAPIを許可していません。

## 1. 最初の設定

管理者でサインインして行います。ルートユーザーには多要素認証を設定し、普段の作業には使わないでください。

1. [CloudFormationのスタック作成画面](https://ap-northeast-1.console.aws.amazon.com/cloudformation/home?region=ap-northeast-1#/stacks/create)を開き、`setup.yaml`をアップロードします。
2. スタック名を`lms-demo-setup`にし、予算アラートを受け取るメールアドレスを入力して作成します。
3. [IAMのユーザー作成画面](https://console.aws.amazon.com/iam/home#/users/create)で`lms-assistant`を作り、コンソールへのアクセスを有効にして、グループ`lms-demo-assistant`に入れます。
4. 作ったユーザーに多要素認証を設定します。

## 2. コンテナを用意する

`main`に変更が入ると、GitHub Actionsが`ghcr.io/okamasaya/wbc-lms:<コミットID>`を作ります。Lightsailが読めるように、最初の1回だけ、GitHubのパッケージ設定で公開に変えます。

## 3. 見本を動かす

スタック名は`lms-demo`、権限（IAMロール）は`lms-demo-deploy`を指定します。

1. 値を入れずに`demo.yaml`を適用します。DBができるまで待ちます。
2. Lightsailの画面でDBのエンドポイントを確認します。
3. `DatabaseHost`にエンドポイント、`Image`にコンテナ名を入れて、もう一度適用します。
4. 出力の`Url`を開きます。管理者は`admin`で、パスワードはSecrets Managerの`lms-demo/admin`にあります。

`DatabaseBlueprint`と`DatabaseBundle`の既定値は、最初の適用の前に、アカウントで選べる値と照らし合わせます。

## 別のAWSアカウントで動かす

同じ2つのファイルとコンテナを使い、環境ごとに変わる値だけを指定します。

| 変わるもの | 指定する場所 |
| --- | --- |
| 名前 | `Name`（2つのファイルで同じ値にし、スタック名にも使う） |
| ドメイン | `AllowedHosts`。Lightsailでの証明書とドメインの登録は別に必要 |
| DBの接続先 | `DatabaseHost` |
| 秘密情報 | 指定しない。アカウントごとにSecrets Managerが新しく作る |
| 教材 | `ItBanks`と`FixedConfigs`。教材を足したコンテナを作り、その中のパスを書く |
| 版 | `Image` |

教材や採点の仕組みを非公開で渡すときは、公開の`ghcr.io`ではなく、非公開のコンテナ置き場（Amazon ECR）が必要です。まだ対応していません。

## 4. 片付ける

スタック`lms-demo`を削除すると、アプリ、DB、パスワードが消え、課金が止まります。学習履歴も消えます。残す場合は、先にLightsailの画面でDBのスナップショットを取ってください。コンテナを無効にするだけでは課金が続きます。
