# 検証結果

2026 年 12 月 22 日に東京をプライマリ、バージニア北部を追加リージョンとして検証しました。既存の IAM Identity Center インスタンスと CloudTrail 証跡を使い、Terraform で 16 リソースを作成しました。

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

実際の AWS アクセスポータルでのパスワード入力からユーザーの無効化までを通した試験は、この検証に含みません。
