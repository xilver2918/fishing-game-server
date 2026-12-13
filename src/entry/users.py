"""신규 사용자 초기화: USER#<sub>/META 와 초기 장비 상태. 이미 있으면 건드리지 않는다.

키 조립은 B 의 dynamodb_keys 를 그대로 써서 B 의 저장 계약과 어긋나지 않게 한다.
초기값(잔액·장비 단계)은 임시이며 A·B 와 합의한다 (config/game.json new_user).
"""

import time
from functools import cache

import boto3
from botocore.exceptions import ClientError
from fishing_game.config.dynamodb import DynamoDBSettings
from fishing_game.model.identifiers import UserId
from fishing_game.repository.dynamodb_keys import upgrade_key, user_key

from entry.settings import game_config


@cache
def _target():
    settings = DynamoDBSettings.from_env()
    return boto3.client("dynamodb", region_name=settings.region), settings.table_name


def _put_if_absent(client, table: str, item: dict) -> bool:
    try:
        client.put_item(
            TableName=table,
            Item=item,
            ConditionExpression="attribute_not_exists(PK)",
        )
        return True
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return False
        raise


def ensure_user(sub: str, display_name: str = "") -> bool:
    """만들었으면 True, 이미 있었으면 False."""
    client, table = _target()
    user = UserId(sub)
    defaults = game_config()["new_user"]
    now = str(int(time.time() * 1000))
    meta = {k: {"S": v} for k, v in user_key(user).items()} | {
        "balance": {"N": str(int(defaults["balance"]))},
        "created_at": {"N": now},
    }
    if display_name:
        meta["display_name"] = {"S": display_name[:32]}
    created = _put_if_absent(client, table, meta)
    for target, state in defaults["upgrades"].items():
        item = {k: {"S": v} for k, v in upgrade_key(user, target).items()} | {
            "state": {"N": str(int(state))},
            "updated_at": {"N": now},
        }
        _put_if_absent(client, table, item)
    return created
