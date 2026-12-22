"""Offline tests. No AWS credentials or external packages required."""
import time
import unittest
from unittest.mock import Mock, patch

from scripts import demo
from src import handler

ENV = {
    "ACCOUNT_ID": "123456789012", "REGIONS": "ap-northeast-1,us-east-1",
    "STORE_ARN": "arn:aws:identitystore::123456789012:identitystore/d-1234567890",
    "TARGET_USER_ID": "demo", "THRESHOLD": "5", "WINDOW_SECONDS": "3600",
}
demo.cfg = {"account": ENV["ACCOUNT_ID"], "store_arn": ENV["STORE_ARN"], "user_id": "demo"}


class HandlerTests(unittest.TestCase):
    def setUp(self):
        self.table = Mock()
        self.table.get_item.return_value = {}
        self.table.meta.client.exceptions.ConditionalCheckFailedException = FileExistsError
        self.table.put_item.side_effect = self.write
        self.store = Mock()

    def write(self, Item, **kwargs):
        self.table.get_item.return_value = {"Item": Item}

    def send(self, event=None):
        return handler.process(event or demo.sample("ap-northeast-1"), ENV, self.table, self.store)

    def test_threshold(self):
        for index in range(4):
            self.assertEqual(self.send()["FailureCount"], index + 1)
        self.store.update_user.assert_not_called()
        self.assertEqual(self.send(demo.sample("us-east-1"))["result"], "disabled")
        self.assertEqual(self.send()["result"], "already_disabled")
        self.store.update_user.assert_called_once_with(
            IdentityStoreId="d-1234567890", UserId="demo",
            Operations=[{"AttributePath": "userStatus", "AttributeValue": "DISABLED"}])

    def test_filter(self):
        for path, value in [
            ("account", "000000000000"), ("region", "eu-west-1"), ("source", "custom"),
            ("detail.userIdentity.onBehalfOf.userId", "other"),
            ("detail.userIdentity.onBehalfOf.identityStoreArn", "other"),
            ("detail.userIdentity.onBehalfOf", None),
            ("detail.additionalEventData.CredentialType", "TOTP"),
            ("detail.serviceEventDetails.CredentialVerification", "Success"),
            ("detail.eventName", "UserAuthentication"), ("detail.eventID", None),
        ]:
            event = demo.sample("ap-northeast-1")
            fields = path.split(".")
            obj = event
            for key in fields[:-1]:
                obj = obj[key]
            obj[fields[-1]] = value
            self.assertEqual(self.send(event)["result"], "ignored", path)
        self.table.get_item.assert_not_called()

    def test_duplicate(self):
        event = demo.sample("ap-northeast-1")
        self.send(event)
        event["id"] = "redelivery"
        self.assertEqual(self.send(event)["result"], "duplicate")
        self.assertEqual(self.send()["FailureCount"], 2)

    def test_ttl_and_out_of_order(self):
        old = {"Failures": {"old": 100, "recent": 3650}, "Version": "v1"}
        item, _ = handler.next_item(old, {}, "late", 3600, 3700, 3600, 5)
        self.assertEqual(item["Failures"], {"recent": 3650, "late": 3600})
        self.assertEqual(item["ExpiresAt"], 7250)
        self.assertIsNone(handler.next_item(item, {}, "old", 100, 3700, 3600, 5)[0])

    def test_expired_pending(self):
        old = {"State": "PENDING", "Failures": {"old": 100}, "Version": "v1"}
        item, action = handler.next_item(old, {}, "new", 3701, 3701, 3600, 5)
        self.assertEqual((action, item["State"], item["FailureCount"]), ("counted", "COUNTING", 1))

    def test_reset_barrier(self):
        old = {"ResetAt": 250}
        for stamp in (249, 250):
            self.assertIsNone(handler.next_item(old, {}, "late", stamp, 260, 3600, 5)[0])

    def test_retry_failed_disable(self):
        for _ in range(4):
            self.send()
        self.store.update_user.side_effect = [RuntimeError("transient error"), None]
        event = demo.sample("ap-northeast-1")
        with self.assertRaises(RuntimeError):
            self.send(event)
        result = self.send(event)
        self.assertEqual((result["result"], result["FailureCount"]), ("disabled", 5))

    def test_write_conflict(self):
        def conflict(**kwargs):
            self.write({"Failures": {"parallel": int(time.time())}, "Version": "v1"})
            self.table.put_item.side_effect = self.write
            raise FileExistsError
        self.table.put_item.side_effect = conflict
        with patch("time.sleep"):
            self.assertEqual(self.send()["FailureCount"], 2)


if __name__ == "__main__":
    unittest.main()
