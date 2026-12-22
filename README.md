# detect-iam-identity-center-login-failures-disable-user

IAM Identity Center のユーザーが直近 1 時間に 5 回パスワード認証に失敗すると、Identity Store の `UpdateUser` API で対象ユーザーを無効化する仕組みを Terraform で構築します。

以前作成した [IAM ユーザーのログイン失敗を検知して複数回失敗すると権限を剥奪する仕組み](https://dev.classmethod.jp/articles/detect-iam-user-login-failures-revoke-permissions/) の IAM Identity Center 版です。

## リソース

- [main.tf](main.tf)
  - 検証ユーザー、Lambda、DynamoDB、CloudWatch Logs、Lambda の実行ロールを作成します。
- [events.tf](events.tf)
  - 各リージョンでパスワード認証の失敗を検知し、プライマリリージョンの EventBridge カスタムイベントバスに転送するルールと IAM ロールを作成します。
- [src/handler.py](src/handler.py)
  - CloudTrail のイベント ID で重複を除いて失敗回数を集計し、5 回目に `userStatus` を `DISABLED` に変更します。
- [scripts/demo.py](scripts/demo.py)
  - 模擬イベントを使った検証、状態の確認、再有効化とカウンターのリセットに使用します。

## 構成図

![東京とバージニア北部で検知したパスワード認証失敗を東京に集約し、Lambda から検証ユーザーを無効化する構成](img/identity-center-lockout.png)

[draw.io 形式の構成図](img/identity-center-lockout.drawio)

図は東京がプライマリ、バージニア北部が追加リージョンの例です。単一リージョンの場合は `additional_regions = []` を指定します。既存の IAM Identity Center インスタンスと CloudTrail 証跡を使用します。

## 検証方法

[構築・検証・削除手順](docs/setup.md) と [検証結果](docs/verification.md) を参照してください。

対象は Terraform で作成する `idc-lockout-demo` だけです。途中で認証が成功しても、直近 1 時間の失敗を累計します。再有効化には管理者の操作が必要です。

> [!CAUTION]
> 模擬イベントでも AWS 上の検証ユーザーが実際に無効になります。第三者の意図的な認証失敗でユーザーが締め出されるおそれがあります。検証用の環境で使用してください。

## 参考

- [AWS IAM Identity Center のユーザーを API で無効化・有効化できるようになったアップデート](https://aws.amazon.com/jp/about-aws/whats-new/2026/12/iam-identity-store-disable-enable-users/)
- [Identity Store API Reference – UpdateUser](https://docs.aws.amazon.com/singlesignon/latest/IdentityStoreAPIReference/API_UpdateUser.html)
- [IAM Identity Center のサインインイベント](https://docs.aws.amazon.com/singlesignon/latest/userguide/understanding-sign-in-events.html)
