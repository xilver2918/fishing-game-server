"""클라이언트 Lobby 메시지 검증과 서버 메시지 모양. AWS 없이 테스트할 수 있다.

형식은 fishing-game-client README 「실시간(Lobby) 메시지 제안안」을 따른다.
"""

import hashlib
import json
import math

MAX_FRAME_BYTES = 2048


class ProtocolError(ValueError):
    """클라이언트에 {"type":"error","code":...} 로 돌려줄 오류."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def parse(body: object) -> dict:
    if not isinstance(body, str) or len(body.encode("utf-8")) > MAX_FRAME_BYTES:
        raise ProtocolError("invalid_message")
    try:
        message = json.loads(body)
    except ValueError:
        raise ProtocolError("invalid_message") from None
    if not isinstance(message, dict) or not isinstance(message.get("type"), str):
        raise ProtocolError("invalid_message")
    return message


def public_id(connection_id: str) -> str:
    """다른 플레이어에게 보이는 ID. 연결 ID 를 그대로 드러내지 않는다."""
    return hashlib.sha256(connection_id.encode("utf-8")).hexdigest()[:12]


def _number(value: object, low: float, high: float, code: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProtocolError(code)
    value = float(value)
    if not math.isfinite(value) or not low <= value <= high:
        raise ProtocolError(code)
    return round(value, 1)


def _direction(value: object, code: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 3:
        raise ProtocolError(code)
    return value


def clean_name(value: object, fallback: str, max_length: int) -> str:
    if not isinstance(value, str):
        return fallback
    name = "".join(ch for ch in value.strip() if ch.isprintable())
    return name[:max_length] or fallback


def validate_join(message: dict, cfg: dict, fallback_name: str) -> tuple[str, str, int]:
    room = message.get("room")
    if room not in cfg["rooms"]:
        raise ProtocolError("invalid_room")
    look = message.get("look", 0)
    if isinstance(look, bool) or not isinstance(look, int) or not 0 <= look < cfg["looks"]:
        look = 0
    name = clean_name(message.get("name"), fallback_name, cfg["max_name_length"])
    return room, name, look


def validate_move(message: dict, cfg: dict) -> tuple[float, float, int, bool]:
    x = _number(message.get("x"), 0, cfg["map_width_px"], "invalid_move")
    y = _number(message.get("y"), 0, cfg["map_height_px"], "invalid_move")
    direction = _direction(message.get("dir"), "invalid_move")
    moving = message.get("moving")
    if not isinstance(moving, bool):
        raise ProtocolError("invalid_move")
    return x, y, direction, moving


def validate_state(message: dict, cfg: dict) -> str:
    state = message.get("state")
    if state not in cfg["states"]:
        raise ProtocolError("invalid_state")
    return state


def player_view(item: dict) -> dict:
    """Connections 테이블 항목 → 클라이언트 player 객체 {id,name,look,x,y,dir,state}."""
    return {
        "id": item["publicId"],
        "name": item.get("name", ""),
        "look": int(item.get("look", 0)),
        "x": float(item.get("x", 0)),
        "y": float(item.get("y", 0)),
        "dir": int(item.get("dir", 3)),
        "state": item.get("state", "idle"),
    }
