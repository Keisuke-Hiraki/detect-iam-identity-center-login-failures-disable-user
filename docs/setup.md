# 構築と検証の手順

## 前提

- IAM Identity Center の組み込みディレクトリを利用する検証環境を用意します。プライマリリージョンで既存のインスタンスを 1 つ参照でき、対象リージョンで管理イベントを記録する CloudTrail 証跡が稼働していることを確認してください。
- Terraform 1.6 以上 2.0 未満、Python 3.11 以上、AWS CLI v2 を使用します。`identitystore describe-user` の結果に `UserStatus` が含まれるバージョンを使用してください。
- 検証ユーザーとは別の管理者プロファイルで操作します。Identity Store のユーザー管理、IAM ロール、EventBridge、Lambda、DynamoDB、CloudWatch Logs などの操作権限が必要です。
- 同名のユーザーやリソースが存在しないことを確認してください。リソース名の接頭辞は `idc-lockout-demo` です。AWS の利用料金が発生する場合があります。

## 構築

リポジトリのルートで実行します。既に適用済みの環境を操作する場合は、適用時の state があるディレクトリを使用してください。

```sh
cp terraform.tfvars.example terraform.tfvars
```

[設定例](../terraform.tfvars.example) をもとに、`terraform.tfvars` を編集します。

| 変数 | 設定内容 |
| --- | --- |
| `profile` | 構築・検証に使う AWS CLI プロファイル名 |
| `account_id` | 操作を許可する 12 桁の AWS アカウント ID |
| `region` | IAM Identity Center のプライマリリージョン。既定は東京 |
| `additional_regions` | サインインイベントを収集する追加リージョン。既定はバージニア北部。追加がなければ `[]` |
| `threshold` | 無効化する失敗回数。既定は 5 回 |
| `window_seconds` | 集計対象の秒数。既定は 3,600 秒 |
| `test_email` | 任意。必要な場合のみ検証者が管理するメールアドレスを指定。未設定時はメールアドレスを登録しません |

```sh
terraform init
terraform validate
terraform plan -out=demo.tfplan
# 対象アカウント、リージョン、作成対象を確認してから実行
terraform apply demo.tfplan
```

ユーザーに対する AWS アカウントやアプリケーションの割り当て、パスワード、MFA は Terraform で設定しません。state や plan にユーザー情報などが含まれるため公開しないでください。

## 検証

[検証スクリプト](../scripts/demo.py) は `terraform output -json demo` からプロファイル、リージョン、検証ユーザー ID を取得します。

### 1. 検知ルールと初期状態

```sh
python3 scripts/demo.py patterns
python3 scripts/demo.py status
```

`patterns` は AWS の TestEventPattern で、各リージョンの収集ルールとプライマリの起動ルールを確認します。PASSWORD の失敗は True、TOTP の失敗は False が期待値です。この操作ではイベントは配信されません。

### 2. 模擬イベントによる無効化

`UserStatus` が `ENABLED`、`FailureCount` が 0 の状態から実行します。以前の検証結果が残っているときは、先に手順 3 のリセットを実行してください。

```sh
python3 scripts/demo.py demo
```

`demo` は Lambda を直接呼び出します。ポータルの認証や EventBridge の転送は経由しません。DynamoDB の書き込みと Identity Store の状態変更は AWS 上で実行します。既定値では 4 回目まで有効、5 回目に無効になります。

1 回ずつ確認する場合は `demo` の代わりに `python3 scripts/demo.py step` を実行します。同じカウンターを使うため、実際のポータルでの検証とは分けてください。

### 3. 検証ユーザーの復旧

```sh
python3 scripts/demo.py reset
python3 scripts/demo.py status
```

進行中の処理が完了してから実行します。管理者側でカウンターを 0 に戻し、無効な場合は `UpdateUser` で `userStatus` を `ENABLED` に変更します。リセット時刻と同じ秒までの遅延イベントを除外するため、`ResetAt` と `State=RESET` のレコードが残ります。

### 4. AWS アクセスポータルで確認する場合

検証ユーザーの初期設定には [管理者によるパスワードのリセット手順](https://docs.aws.amazon.com/singlesignon/latest/userguide/reset-password-for-user.html) を参照してください。管理者のセッションと検証用のブラウザを分け、既存の MFA ポリシーに従ってください。初回のメール OTP は集計対象外です。検証開始前に模擬イベントのカウントをリセットします。

| 確認先 | 確認する項目 |
| --- | --- |
| CloudTrail のイベント履歴 | `signin.amazonaws.com` の `CredentialVerification`、`additionalEventData.CredentialType`、`serviceEventDetails.CredentialVerification`、`userIdentity.onBehalfOf` |
| DynamoDB の `idc-lockout-demo` テーブル | `FailureCount`、`State`、`ExpiresAt` |
| IAM Identity Center のユーザー詳細 | `idc-lockout-demo` の有効・無効 |
| CloudWatch Logs の `/aws/lambda/idc-lockout-demo` | 判定結果と処理エラー。保持期間は 7 日間 |

CloudTrail 経由の配信には遅延や欠落の可能性があります。ポータルの表示と AWS 側の状態をそれぞれ確認し、検証後は手順 3 で復旧します。

## 判定の仕組み

- `events.tf` では `aws.signin` から届く `AWS Service Event via CloudTrail` のうち、`CredentialVerification` が `Failure` で、認証種別が `PASSWORD` のものに絞ります。MFA や外部 IdP 側の失敗は集計しません。
- EventBridge と Lambda の両方で `identityStoreArn` と `userId` を照合します。対象を識別できないイベントは除外します。Lambda の `identitystore:UpdateUser` 権限は検証用ストアとユーザーの ARN に限定しています。
- CloudTrail の `eventID` で重複を除き、処理時刻から直近の `eventTime` を数えます。DynamoDB の条件付き書き込みが競合したら再読込します。TTL は期限切れデータの削除用です。物理削除を待たず、次の判定時に期限外の失敗を除きます。
- 閾値で `PENDING` を保存し、UpdateUser 成功後に `DISABLED` を記録します。更新に失敗した場合は、イベントが再配信されて閾値を引き続き満たしていれば再試行します。エラー時はログとユーザー状態を確認してください。
- [ユーザーの無効化](https://docs.aws.amazon.com/singlesignon/latest/userguide/disableuser.html) で新規のサインインを防ぎます。発行済みの AWS セッションを取り消す処理や、時間経過による自動再有効化は実装していません。

## ローカルの単体テスト

AWS への接続は不要です。

```sh
python3 -B -m unittest discover -s tests -v
```

## 削除

必要な記録を保存し、元の state があるディレクトリで削除対象を確認します。検証ユーザー、DynamoDB テーブル、ロググループなどが削除されます。

```sh
terraform plan -destroy
terraform destroy
```
