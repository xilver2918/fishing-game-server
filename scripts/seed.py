"""배포 직후 한 번: 물고기별 첫 시세(MARKET#f/QUOTE)와 강화 정책(POLICY#t/UPG#s)을 넣는다.

  python scripts/seed.py --table fishing-game-dev            # 없는 항목만 추가
  python scripts/seed.py --table fishing-game-dev --update-policy   # 강화 정책 값을 덮어쓰기

시세 항목은 이미 있으면 건드리지 않는다(가격·주기를 되돌리면 B 의 주기 조건이 깨진다).
키 모양은 B 의 dynamodb_keys(quote_key, policy_key)와 같다.
"""

import argparse
import json
import time
from pathlib import Path
from urllib.parse import quote

import boto3
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[1]


def component(value: str) -> str:
    return quote(value, safe="", encoding="utf-8")


def put(client, table: str, item: dict, *, overwrite: bool) -> str:
    kwargs = {"TableName": table, "Item": item}
    if not overwrite:
        kwargs["ConditionExpression"] = "attribute_not_exists(PK)"
    try:
        client.put_item(**kwargs)
        return "written"
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return "exists"
        raise


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--table", required=True)
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--update-policy", action="store_true")
    args = parser.parse_args(argv)

    config = json.loads((ROOT / "config" / "game.json").read_text(encoding="utf-8"))
    client = boto3.client("dynamodb", region_name=args.region)
    now = str(int(time.time() * 1000))
    version = config["policy_version"]

    for fish_id, spec in config["fish"].items():
        item = {
            "PK": {"S": f"MARKET#{component(fish_id)}"},
            "SK": {"S": "QUOTE"},
            "price": {"N": str(int(spec["base_price"]))},
            "version": {"N": "0"},
            "cycle_id": {"N": "0"},
            "policy_version": {"S": version},
            "updated_at": {"N": now},
        }
        print(f"quote {fish_id}: {put(client, args.table, item, overwrite=False)}")

    for target, steps in config["upgrades"].items():
        for step in steps:
            item = {
                "PK": {"S": f"POLICY#{component(target)}"},
                "SK": {"S": f"UPG#{int(step['state'])}"},
                "next_state": {"N": str(int(step["next_state"]))},
                "cost": {"N": str(int(step["cost"]))},
                "policy_version": {"S": version},
            }
            result = put(client, args.table, item, overwrite=args.update_policy)
            print(f"policy {target} {step['state']}->{step['next_state']}: {result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
