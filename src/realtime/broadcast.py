"""API Gateway Management API 로 연결에 메시지를 보낸다. 끊긴 연결은 지운다."""

import json
import logging
import os
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from functools import cache

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from realtime import store

log = logging.getLogger(__name__)
_WORKERS = 8


@cache
def _client():
    return boto3.client(
        "apigatewaymanagementapi",
        endpoint_url=os.environ["FISHING_WS_ENDPOINT"],
        config=Config(connect_timeout=1, read_timeout=2, retries={"total_max_attempts": 1}),
    )


def encode(message: dict) -> bytes:
    return json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def send(connection_id: str, message: dict | bytes) -> bool:
    data = message if isinstance(message, bytes) else encode(message)
    try:
        _client().post_to_connection(ConnectionId=connection_id, Data=data)
        return True
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") == "GoneException":
            store.delete(connection_id)
        else:
            log.warning("post_to_connection failed: %s", error.response.get("Error", {}).get("Code"))
        return False


def send_many(connection_ids: Iterable[str], message: dict, *, exclude: str | None = None) -> int:
    data = encode(message)
    targets = [cid for cid in dict.fromkeys(connection_ids) if cid != exclude]
    if not targets:
        return 0
    if len(targets) == 1:
        return int(send(targets[0], data))
    with ThreadPoolExecutor(max_workers=min(_WORKERS, len(targets))) as pool:
        return sum(pool.map(lambda cid: send(cid, data), targets))


def to_room(room: str, message: dict, *, exclude: str | None = None) -> int:
    return send_many((m["connectionId"] for m in store.room_members(room)), message, exclude=exclude)


def to_everyone(message: dict) -> int:
    return send_many(store.all_connection_ids(), message)
