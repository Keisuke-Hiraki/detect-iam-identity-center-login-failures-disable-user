"""Exercise only the Terraform-created demo user, with synthetic events."""
import argparse
import json
import subprocess
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(*args):
    out = subprocess.check_output(args, cwd=ROOT, text=True)
    return json.loads(out) if out.strip() else {}


def aws(*args, region=None):
    return run("aws", "--no-cli-pager", "--output", "json", "--profile", cfg["profile"],
               "--region", region or cfg["region"], *args)


def status():
    user = aws("identitystore", "describe-user", *identity)
    if user["UserName"] != "idc-lockout-demo" or user["UserId"] != cfg["user_id"]:
        raise SystemExit("Unexpected demo user")
    item = aws("dynamodb", "get-item", "--table-name", cfg["table"], "--consistent-read",
               "--key", json.dumps(key)).get("Item", {})
    print(json.dumps({"UserName": user["UserName"], "UserStatus": user["UserStatus"],
                      "FailureCount": int(item.get("FailureCount", {}).get("N", 0)),
                      "State": item.get("State", {}).get("S", "EMPTY")}), flush=True)
    return user["UserStatus"], item


def sample(region, factor="PASSWORD"):
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "version": "0", "id": str(uuid.uuid4()), "account": cfg["account"],
        "region": region, "time": stamp, "resources": [],
        "source": "aws.signin", "detail-type": "AWS Service Event via CloudTrail",
        "detail": {
            "eventSource": "signin.amazonaws.com", "eventType": "AwsServiceEvent",
            "eventName": "CredentialVerification", "eventID": str(uuid.uuid4()),
            "eventTime": stamp, "awsRegion": region,
            "additionalEventData": {"CredentialType": factor},
            "serviceEventDetails": {"CredentialVerification": "Failure"},
            "userIdentity": {"type": "IdentityCenterUser", "onBehalfOf": {
                "identityStoreArn": cfg["store_arn"], "userId": cfg["user_id"]
            }}
        }
    }


def patterns():
    for region in cfg["regions"]:
        rules = [("default", cfg["function_name"] + "-collect", region),
                 (cfg["bus"], cfg["rule"], cfg["region"])]
        for bus, name, location in rules:
            rule = aws("events", "describe-rule", "--name", name, "--event-bus-name", bus,
                       region=location)
            if rule["State"] != "ENABLED":
                raise SystemExit("Rule not enabled")
            for factor in ["PASSWORD", "TOTP"]:
                matches = aws("events", "test-event-pattern", "--event-pattern",
                              rule["EventPattern"], "--event", json.dumps(sample(region, factor)),
                              region=location)["Result"]
                print(region, name, factor, matches, flush=True)
                if matches != (factor == "PASSWORD"):
                    raise SystemExit("Unexpected EventBridge match")


def invoke(event):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "response.json"
        meta = aws("lambda", "invoke", "--function-name", cfg["function_name"],
                   "--cli-binary-format", "raw-in-base64-out",
                   "--payload", json.dumps(event), str(path))
        result = json.loads(path.read_text())
        print(json.dumps(result), flush=True)
        if meta.get("FunctionError"):
            raise SystemExit("Lambda error, inspect the log group")
        return result


def reset():
    # Keep a cutoff for delayed deliveries, including events from synthetic tests.
    state, item = status()
    now = int(time.time())
    marker = {**key, "ResetAt": {"N": str(now)}, "FailureCount": {"N": "0"},
              "Version": {"S": str(uuid.uuid4())}, "State": {"S": "RESET"},
              "ExpiresAt": {"N": str(now + cfg["window_seconds"])}}
    guard = ["--condition-expression", "attribute_not_exists(UserId)"]
    if item:
        guard = ["--condition-expression", "#v = :v", "--expression-attribute-names",
                 '{"#v":"Version"}', "--expression-attribute-values",
                 json.dumps({":v": item["Version"]})]
    aws("dynamodb", "put-item", "--table-name", cfg["table"], "--item", json.dumps(marker), *guard)
    if state == "DISABLED":
        aws("identitystore", "update-user", *identity, "--operations",
            '[{"AttributePath":"userStatus","AttributeValue":"ENABLED"}]')
    time.sleep(1)
    if status()[0] != "ENABLED":
        raise SystemExit("Check the user status again")


def demo():
    state, item = status()
    if state != "ENABLED" or item.get("FailureCount", {}).get("N", "0") != "0":
        raise SystemExit("Run reset before demo")
    if invoke(sample(cfg["region"], "TOTP"))["result"] != "ignored":
        raise SystemExit("TOTP should be ignored")
    for index in range(1, cfg["threshold"] + 1):
        event = sample(cfg["regions"][(index - 1) % len(cfg["regions"])])
        answer = invoke(event)
        if answer.get("FailureCount") != index:
            raise SystemExit("Counter mismatch")
        if index == 1 and cfg["threshold"] > 1:
            event["id"] = str(uuid.uuid4())
            if invoke(event)["result"] != "duplicate":
                raise SystemExit("Duplicate was not ignored")
        if index in (1, cfg["threshold"] - 1, cfg["threshold"]):
            expected = "DISABLED" if index == cfg["threshold"] else "ENABLED"
            if status()[0] != expected:
                raise SystemExit("Unexpected UserStatus")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["status", "patterns", "step", "demo", "reset"])
    action = parser.parse_args().action
    cfg = run("terraform", "output", "-json", "demo")
    if aws("sts", "get-caller-identity")["Account"] != cfg["account"]:
        raise SystemExit("Wrong AWS account")
    identity = ["--identity-store-id", cfg["store_id"], "--user-id", cfg["user_id"]]
    key = {"UserId": {"S": cfg["user_id"]}}
    if action == "step":
        status()
        invoke(sample(cfg["region"]))
        status()
    else:
        {"status": status, "patterns": patterns, "demo": demo, "reset": reset}[action]()
