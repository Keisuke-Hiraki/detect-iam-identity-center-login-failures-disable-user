# 検証結果

2026 年 12 月 22 日に東京をプライマリ、バージニア北部を追加リージョンとして検証しました。既存の IAM Identity Center インスタンスと CloudTrail 証跡を使い、Terraform で 16 リソースを作成しました。

## AWS アクセスポータルでの検証

東京リージョンの AWS アクセスポータルで、検証ユーザー `idc-lockout-demo` のパスワード認証に直近 1 時間で 5 回失敗すると、**5 回目の失敗を受けてユーザーが無効になることを確認しました**。以下の時刻はすべて日本時間です。

### パスワード設定後の動作

事前に正しいパスワードを入力し、MFA デバイスの登録画面まで進みました。CloudTrail でも `CredentialVerification` の認証種別が `PASSWORD`、結果が `Success` でした。確認したのはパスワード認証の成功までです。MFA 登録とポータルへのサインイン完了は確認していません。

初期設定中の失敗回数を 0 に戻し、検証ユーザーで誤ったパスワードを入力しました。CloudTrail に記録された 5 件のパスワード認証失敗の時刻は、DynamoDB の `Failures` に保存された 5 件の時刻とすべて一致しました。

| 時刻 | 操作・イベント | 確認結果 |
| --- | --- | --- |
| 10:50:41 | 1 回目の失敗 | DynamoDB の `FailureCount` は 1、`State` は `COUNTING` |
| 10:57:06 | 2 回目の失敗 | CloudTrail と DynamoDB の失敗記録で確認 |
| 10:57:18 | 3 回目の失敗 | `FailureCount` は 3。ポータルに「Security check」が表示された |
| 10:59:09 | 4 回目の失敗 | `FailureCount` は 4、`State` は `COUNTING`。再び「Security check」が表示された |
| 11:02:16 | 5 回目の失敗 | CloudTrail に `CredentialVerification` の `Failure` が記録された |
| 11:02:24 | Lambda が Identity Store の `UpdateUser` を実行 | 実行後に `FailureCount = 5`、`State = DISABLED`、IAM Identity Center のユーザー詳細で「無効」を確認 |

5 回目の失敗から `UpdateUser` の実行までの差は、今回の CloudTrail の記録では 8 秒でした。イベントの配信時間や「Security check」が表示されるタイミングは、検証環境や試行ごとに変わる可能性があります。

### 無効化後に同じパスワードで確認

11:47:17 に新しいサインイン画面で、無効化前にパスワード認証を通過したのと同じパスワードを入力しました。MFA 登録画面には進めず、次のメッセージが表示されました。

> サインイン認証情報を確認できませんでした。もう一度試してください。

誤ったパスワードを入力した場合も同じ表示でした。試行後に `DescribeUser` で `UserStatus = DISABLED`、DynamoDB で `FailureCount = 5` を確認しました。同時刻の CloudTrail の失敗イベントは `userIdentity.type = Unknown` で、ユーザー ID が含まれていないため、そのイベント単独では検証ユーザーと特定できません。

その後、13:40:10 に検証ユーザーの `EnableUser` が別途記録され、再確認時の状態は `ENABLED` でした。DynamoDB の TTL は集計レコードの削除用で、ユーザーを自動で再有効化する処理はありません。

### パスワード未設定時との比較

パスワードを設定する前にも、別の試験で 1 回目から 4 回目まで `FailureCount` が増え、5 回目にユーザーが無効になりました。管理者が `python3 scripts/demo.py reset` を実行し、`UserStatus = ENABLED`、`FailureCount = 0`、`State = RESET` に戻した後、パスワードを設定して上記の試験を行いました。

## 模擬イベントからユーザーの無効化・再有効化まで

`python3 scripts/demo.py demo` で Lambda を直接呼び出し、`reset` で復旧しました。入力は模擬データです。失敗回数は実際の DynamoDB に保存し、ユーザー状態は Identity Store の `DescribeUser` で確認しました。

| 入力 | Lambda の結果 | FailureCount | UserStatus |
| --- | --- | ---: | --- |
| 開始 | — | 0 | ENABLED |
| TOTP の失敗 | ignored | 変化なし | — |
| パスワードの失敗 1 回目 | counted | 1 | — |
| 同じ CloudTrail eventID を再送 | duplicate | 1 | ENABLED |
| 2 回目 | counted | 2 | — |
| 3 回目 | counted | 3 | — |
| 4 回目 | counted | 4 | ENABLED |
| 5 回目 | disabled | 5 | DISABLED |
| 管理者が reset を実行 | — | 0 | ENABLED |

「—」はその時点では確認していない項目、または該当しない項目です。

## 個別に確認した内容

- 東京の既存の CloudTrail イベントで、PASSWORD と TOTP の失敗を区別できることと、対象判定に使う `onBehalfOf` の項目を確認しました。
- 東京とバージニア北部のデフォルトバスに独自のテストイベントを各 1 件送信し、東京のカスタムバスを経由して Lambda に届くことを確認しました。この試験中だけ 3 件の専用ルールを疎通確認用に変更しました。Lambda は認証イベント以外を `ignored` として扱いました。
- ルールを復元後、AWS の TestEventPattern で両リージョンの PASSWORD の失敗が一致し、TOTP の失敗が一致しないことを確認しました。
- ローカルの単体テストは 8 件成功し、最終の Terraform plan は変更なしでした。
