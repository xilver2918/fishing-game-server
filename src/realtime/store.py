"""Connections 테이블 (connectionId → userId, publicId, room, 위치·상태)."""

import os
import time
from decimal import Decimal
from functools import cache

import boto3
from boto3.dynamodb.conditions import Key

# API Gateway WebSocket 연결은 최대 2시간. 끊김 이벤트를 놓친 항목은 TTL 로 지운다.
CONNECTION_TTL_SEC = 3 * 3600


@cache
def _table():
    return boto3.resource("dynamodb").Table(os.environ["FISHING_CONNECTIONS_TABLE"])


def put_connection(connection_id: str, user_id: str, public_id: str, name: str) -> None:
    now = int(time.time())
    _table().put_item(
        Item={
            "connectionId": connection_id,
            "userId": user_id,
            "publicId": public_id,
            "name": name,
            "connectedAt": now,
            "ttl": now + CONNECTION_TTL_SEC,
        }
    )


def get(connection_id: str) -> dict | None:
    return _table().get_item(Key={"connectionId": connection_id}).get("Item")


def delete(connection_id: str) -> dict | None:
    return _table().delete_item(Key={"connectionId": connection_id}, ReturnValues="ALL_OLD").get("Attributes")


def join(
    connection_id: str, room: str, name: str, look: int, x: float, y: float,
    direction: int = 3, state: str = "idle",
) -> dict:
    return _table().update_item(
        Key={"connectionId": connection_id},
        UpdateExpression="SET room = :room, #name = :name, look = :look, x = :x, y = :y, #dir = :dir, #state = :state",
        ConditionExpression="attribute_exists(connectionId)",
        ExpressionAttributeNames={"#name": "name", "#dir": "dir", "#state": "state"},
        ExpressionAttributeValues={
            ":room": room,
            ":name": name,
            ":look": look,
            ":x": Decimal(str(x)),
            ":y": Decimal(str(y)),
            ":dir": direction,
            ":state": state,
        },
        ReturnValues="ALL_NEW",
    )["Attributes"]


def update_position(connection_id: str, x: float, y: float, direction: int) -> None:
    _table().update_item(
        Key={"connectionId": connection_id},
        UpdateExpression="SET x = :x, y = :y, #dir = :dir",
        ConditionExpression="attribute_exists(connectionId)",
        ExpressionAttributeNames={"#dir": "dir"},
        ExpressionAttributeValues={":x": Decimal(str(x)), ":y": Decimal(str(y)), ":dir": direction},
    )


def update_state(connection_id: str, state: str) -> None:
    _table().update_item(
        Key={"connectionId": connection_id},
        UpdateExpression="SET #state = :state",
        ConditionExpression="attribute_exists(connectionId)",
        ExpressionAttributeNames={"#state": "state"},
        ExpressionAttributeValues={":state": state},
    )


def _query_all(**kwargs) -> list[dict]:
    items, start = [], None
    while True:
        if start:
            kwargs["ExclusiveStartKey"] = start
        page = _table().query(**kwargs)
        items.extend(page.get("Items", []))
        start = page.get("LastEvaluatedKey")
        if not start:
            return items


def room_members(room: str) -> list[dict]:
    return _query_all(IndexName="room-index", KeyConditionExpression=Key("room").eq(room))


def user_connections(user_id: str) -> list[dict]:
    return _query_all(IndexName="user-index", KeyConditionExpression=Key("userId").eq(user_id))


def all_connection_ids() -> list[str]:
    ids, start = [], None
    while True:
        kwargs = {"ProjectionExpression": "connectionId"}
        if start:
            kwargs["ExclusiveStartKey"] = start
        page = _table().scan(**kwargs)
        ids.extend(item["connectionId"] for item in page.get("Items", []))
        start = page.get("LastEvaluatedKey")
        if not start:
            return ids
