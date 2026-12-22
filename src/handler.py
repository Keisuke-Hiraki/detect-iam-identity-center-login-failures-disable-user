"""Count recent password failures for the single demo user."""
import json
import os
import random
import time
import uuid
from datetime import datetime


def failure(event, env):
    detail = event.get("detail") or {}
    identity = detail.get("userIdentity") or {}
    subject = identity.get("onBehalfOf") or {}
    if not (
        event.get("account") == env["ACCOUNT_ID"]
        and event.get("region") in env["REGIONS"].split(",")
        and event.get("source") == "aws.signin"
        and event.get("detail-type") == "AWS Service Event via CloudTrail"
        and detail.get("eventSource") == "signin.amazonaws.com"
        and detail.get("eventName") == "CredentialVerification"
        and (detail.get("additionalEventData") or {}).get("CredentialType") == "PASSWORD"
        and (detail.get("serviceEventDetails") or {}).get("CredentialVerification") == "Failure"
        and identity.get("type") == "IdentityCenterUser"
        and subject.get("identityStoreArn") == env["STORE_ARN"]
        and subject.get("userId") == env["TARGET_USER_ID"]
        and detail.get("eventID")
        and detail.get("eventTime")
    ):
        return None
    timestamp = datetime.fromisoformat(detail["eventTime"])
    if timestamp.tzinfo is None:
        return None
    return detail["eventID"], int(timestamp.timestamp())


def next_item(old, key, event_id, timestamp, now, window, threshold):
    # DynamoDB TTL cleanup is asynchronous. Filter by CloudTrail event time here.
    if timestamp <= max(now - window, old.get("ResetAt", 0)) or timestamp > now + 60:
        return None, "outside_window"
    live = {k: int(v) for k, v in old.get("Failures", {}).items() if v > now - window}
    if old.get("State") == "DISABLED" and live:
        return None, "already_disabled"
    if old.get("State") == "PENDING" and len(live) >= threshold:
        # Redelivery after a failed UpdateUser must retry the side effect.
        return old, "retry"
    if event_id in live:
        return None, "duplicate"

    live[event_id] = timestamp
    return {
        **key,
        "Failures": live,
        "FailureCount": len(live),
        "ExpiresAt": max(live.values()) + window,
        "ResetAt": int(old.get("ResetAt", 0)),
        "Version": str(uuid.uuid4()),
        "State": "PENDING" if len(live) >= threshold else "COUNTING",
    }, "counted"


def save(table, old, item):
    condition = {"ConditionExpression": "attribute_not_exists(UserId)"}
    if old:
        condition = {
            "ConditionExpression": "#v = :v",
            "ExpressionAttributeNames": {"#v": "Version"},
            "ExpressionAttributeValues": {":v": old["Version"]},
        }
    try:
        table.put_item(Item=item, **condition)
        return True
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        return False


def process(event, env, table, store):
    pair = failure(event, env)
    if not pair:
        return {"result": "ignored"}
    event_id, timestamp = pair
    key = {"UserId": env["TARGET_USER_ID"]}
    for attempt in range(10):
        old = table.get_item(Key=key, ConsistentRead=True).get("Item", {})
        item, result = next_item(old, key, event_id, timestamp, int(time.time()),
                                 int(env["WINDOW_SECONDS"]), int(env["THRESHOLD"]))
        if not item:
            return {"result": result}
        if result == "retry" or save(table, old, item):
            break
        time.sleep(random.uniform(0.01, 0.03) * (attempt + 1))
    else:
        raise RuntimeError("Concurrent changes, retry this event")

    if item["State"] == "PENDING":
        store.update_user(
            IdentityStoreId=env["STORE_ARN"].split("/")[-1],
            UserId=env["TARGET_USER_ID"],
            Operations=[{"AttributePath": "userStatus", "AttributeValue": "DISABLED"}],
        )
        finished = {**item, "State": "DISABLED", "Version": str(uuid.uuid4())}
        if not save(table, item, finished):
            return {"result": "state_changed"}
        result = "disabled"
    return {"result": result, "FailureCount": int(item["FailureCount"]), "eventID": event_id}


def lambda_handler(event, context):
    import boto3

    table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    response = process(event, os.environ, table, boto3.client("identitystore"))
    print(json.dumps(response))
    return response
