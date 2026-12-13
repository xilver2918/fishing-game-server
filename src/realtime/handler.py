"""WebSocket $connect / $disconnect / $default."""

import logging

from botocore.exceptions import ClientError

from entry.settings import game_config
from realtime import broadcast, store
from realtime.protocol import (
    ProtocolError,
    parse,
    player_view,
    public_id,
    validate_join,
    validate_move,
    validate_state,
)

log = logging.getLogger(__name__)
log.setLevel(logging.INFO)

_OK = {"statusCode": 200}


def _cfg() -> dict:
    return game_config()["realtime"]


def _connect(ctx: dict) -> dict:
    authorizer = ctx.get("authorizer") or {}
    user_id = authorizer.get("userId")
    if not user_id:
        return {"statusCode": 401}
    connection_id = ctx["connectionId"]
    pid = public_id(connection_id)
    name = (authorizer.get("name") or "")[: _cfg()["max_name_length"]] or f"낚시꾼{pid[-4:]}"
    store.put_connection(connection_id, user_id, pid, name)
    try:
        from entry.users import ensure_user  # B 코드가 있는 배포 ZIP 에서만

        ensure_user(user_id, name)
    except Exception:  # noqa: BLE001 - 접속은 허용하고 다음 접속 때 다시 시도
        log.exception("ensure_user failed")
    return _OK


def _disconnect(ctx: dict) -> dict:
    old = store.delete(ctx["connectionId"])
    if old and old.get("room"):
        broadcast.to_room(old["room"], {"type": "left", "id": old["publicId"]})
    return _OK


def _join(connection_id: str, me: dict, message: dict) -> None:
    cfg = _cfg()
    room, name, look = validate_join(message, cfg, me.get("name") or f"낚시꾼{me['publicId'][-4:]}")
    if me.get("room") == room and "x" in me:
        # 같은 방 재입장(닉네임·외형 변경): 위치·방향·상태를 그대로 두고 이름·외형만 바꾼다.
        me = store.join(connection_id, room, name, look, float(me["x"]), float(me["y"]),
                        int(me.get("dir", 3)), str(me.get("state", "idle")))
    else:
        if me.get("room"):
            broadcast.to_room(me["room"], {"type": "left", "id": me["publicId"]}, exclude=connection_id)
        x, y = cfg["spawn_px"]
        me = store.join(connection_id, room, name, look, x, y)
    others = [m for m in store.room_members(room) if m["connectionId"] != connection_id]
    broadcast.send(connection_id, {
        "type": "welcome",
        "you": player_view(me),
        "players": [player_view(m) for m in others],
    })
    broadcast.send_many((m["connectionId"] for m in others), {"type": "joined", "player": player_view(me)})


def _default(ctx: dict, body: object) -> dict:
    connection_id = ctx["connectionId"]
    try:
        message = parse(body)
        kind = message["type"]
        if kind == "ping":
            return _OK
        me = store.get(connection_id)
        if me is None:
            raise ProtocolError("not_connected")
        if kind == "join":
            _join(connection_id, me, message)
        elif kind == "move":
            x, y, direction, moving = validate_move(message, _cfg())
            if not me.get("room"):
                raise ProtocolError("not_joined")
            store.update_position(connection_id, x, y, direction)
            broadcast.to_room(me["room"], {
                "type": "moved", "id": me["publicId"], "x": x, "y": y, "dir": direction, "moving": moving,
            }, exclude=connection_id)
        elif kind == "state":
            state = validate_state(message, _cfg())
            if not me.get("room"):
                raise ProtocolError("not_joined")
            store.update_state(connection_id, state)
            broadcast.to_room(me["room"], {"type": "state", "id": me["publicId"], "state": state}, exclude=connection_id)
        else:
            raise ProtocolError("unknown_type")
    except ProtocolError as error:
        broadcast.send(connection_id, {"type": "error", "code": error.code})
    except ClientError as error:
        log.warning("dynamodb error: %s", error.response.get("Error", {}).get("Code"))
        broadcast.send(connection_id, {"type": "error", "code": "temporarily_unavailable"})
    return _OK


def lambda_handler(event, context):
    ctx = event.get("requestContext") or {}
    route = ctx.get("routeKey")
    if route == "$connect":
        return _connect(ctx)
    if route == "$disconnect":
        return _disconnect(ctx)
    return _default(ctx, event.get("body"))
